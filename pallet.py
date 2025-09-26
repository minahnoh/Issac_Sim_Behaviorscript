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

# Initialize the event dispatcher interface for sending and receiving events
event_dispatcher = carb.eventdispatcher.get_eventdispatcher_interface()
# Initialize settings interface for storing and retrieving simulation data
dms = carb.settings.get_settings()

# Event names for sending
EVT_CHANGE_PALLET_STATUS = "EVT_CHANGE_PALLET_STATUS"  # Event to change pallet status
EVT_AVAILABLE_PALLET = "EVT_AVAILABLE_PALLET"  # Event to indicate pallet availability


class Pallet:
    def __init__(self, pallet_id):
        """Initialize a Pallet object.

        Args:
            pallet_id: Unique identifier for the pallet.
        """
        self.pallet_id = pallet_id  # Store pallet identifier
        self.pallet_status = "released"  # Set initial status: seized or released


class PalletManager(BehaviorScript):
    BEHAVIOR_NS = "PalletManageBehavior"  # Namespace for behavior attributes

    VARIABLES_TO_EXPOSE = [
        {"attr_name": "pallet_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]  # List of variables to expose in the USD prim

    def on_init(self):
        """Initialize the PalletManager behavior script.

        Sets up the pallet ID, creates a Pallet object, and registers the pallet in DMS.
        Sends an event to indicate pallet availability.
        """
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:pallet_id"  # Construct full path for exposed attribute
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)  # Expose variables to the prim
        pallet_id = get_exposed_variable(self.prim, full_path)  # Retrieve pallet ID from prim
        self.pallet = Pallet(pallet_id)  # Create Pallet object with the retrieved ID
        pallet_dict = {str(self.pallet.pallet_id): self.pallet.pallet_status}  # Create dictionary with pallet ID and status
        # Register pallet in DMS and send availability event
        self.send_event_to_resource_assigner(EVT_AVAILABLE_PALLET, pallet_id)  # Notify resource assigner of pallet availability
        dms.set(f"simulation/available_pallet_list/{pallet_id}", pallet_id)  # Store pallet ID in DMS
        # dms.set("simulation/pallet_status", pallet_dict)  # Commented out pallet status storage

    def on_play(self):
        """Handle the start of the simulation.

        Sends an event to indicate the pallet is available.
        """
        # self._log_message(f"Pallet {self.pallet_id} simulation started")  # Commented out log message
        # dms.set(f"simulation/available_pallet_list/{self.pallet.pallet_id}", self.pallet.pallet_id)  # Commented out redundant DMS set
        self.send_event_to_resource_assigner(EVT_AVAILABLE_PALLET, self.pallet.pallet_id)  # Notify resource assigner of pallet availability

    def on_stop(self):
        """Handle simulation stop.

        Cleans up DMS settings for the pallet and reinitializes the script.
        """
        dms.destroy_item(f"simulation/available_pallet_list/{self.pallet.pallet_id}")  # Remove pallet from available list in DMS
        dms.destroy_item("simulation/pallet_status")  # Remove pallet status from DMS
        dms.set(f"simulation/available_pallet_list/{self.pallet.pallet_id}", self.pallet.pallet_id)  # Re-register pallet in DMS
        self.on_init()  # Reinitialize the script

    def send_event_to_resource_assigner(self, event_name, pallet_id):
        """Send an event to the resource assigner with pallet information.

        Args:
            event_name: The name of the event to dispatch.
            pallet_id: The ID of the pallet.
        """
        event_dispatcher.dispatch_event(
            event_name=str(event_name),
            payload={
                "pallet": pallet_id  # Payload contains pallet ID
            }
        )