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

EVT_CHANGE_PALLET_STATUS = "EVT_CHANGE_PALLET_STATUS"
EVT_AVAILABLE_PALLET = "EVT_AVAILABLE_PALLET"


class Pallet():
    def __init__(self, pallet_id):
        self.pallet_id = pallet_id
        self.pallet_status = "released" # seized, released

class PalletManager(BehaviorScript):
    BEHAVIOR_NS = "PalletManageBehavior"
    
    VARIABLES_TO_EXPOSE = [
        {"attr_name": "pallet_id", "attr_type": Sdf.ValueTypeNames.Int, "default_value": 1},
    ]

    def on_init(self):
        full_path = f"{EXPOSED_ATTR_NS}:{self.BEHAVIOR_NS}:pallet_id"
        create_exposed_variables(self.prim, EXPOSED_ATTR_NS, self.BEHAVIOR_NS, self.VARIABLES_TO_EXPOSE)
        pallet_id = get_exposed_variable(self.prim, full_path)
        self.pallet = Pallet(pallet_id)
        pallet_dict = {str(self.pallet.pallet_id): self.pallet.pallet_status}
        # Register pallet in settings
        self.send_event_to_resource_assigner(EVT_AVAILABLE_PALLET, pallet_id)
        settings.set(f"simulation/available_pallet_list/{pallet_id}", pallet_id)
        #settings.set("simulation/pallet_status", pallet_dict)
        
    def on_play(self):
        # self._log_message(f"Pallet {self.pallet_id} simulation started")
        #settings.set(f"simulation/available_pallet_list/{self.pallet.pallet_id}", self.pallet.pallet_id)
        self.send_event_to_resource_assigner(EVT_AVAILABLE_PALLET, self.pallet.pallet_id)
    

    def on_stop(self):
        # 만들었던 셋팅값 초기화 하는거 추가
        settings.destroy_item(f"simulation/available_pallet_list/{self.pallet.pallet_id}")
        settings.destroy_item("simulation/pallet_status")
        settings.set(f"simulation/available_pallet_list/{self.pallet.pallet_id}", self.pallet.pallet_id)
        self.on_init()

    def send_event_to_resource_assigner(self, event_name, pallet_id):
            event_dispatcher.dispatch_event(
                event_name=str(event_name),
                payload={
                "pallet": pallet_id
                }
            )
