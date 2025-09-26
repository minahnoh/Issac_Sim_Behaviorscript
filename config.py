""" Simulation settings """

# AGV settings
AGV_ID = {
    "/World/AGV___MaxMover__Fork_Over_Leg": "01"
}
AGV_PRIM = list(AGV_ID.keys())


# Printer settings
PRINTER_IDS = {
    "//World/agv_target_pos/_Dprinter01_pos": "01",
    "/World/agv_target_pos/stacker02_pos": "02",
}
PRINTER_PRIM = list(PRINTER_IDS.keys())
PRINTER_JOB_DURATION = 15.0

# Stacker settings
STACKER_01_PRIM = "/World/agv_target_pos/stacker01_pos"
STACKER_02_PRIM = "/World/agv_target_pos/stacker02_pos"


# Order settings
ITEMS_PER_ORDER = 150
ITEMS_PER_JOB = 50

# Event Types
EVT_ORDER_JOBS_READY   = "order:jobs_ready"
EVT_PRINTER_REQ_STATE  = "printer:request_state"
EVT_PRINTER_STATE      = "printer:state"
EVT_PRINTER_START_JOB  = "printer:start_job"
EVT_PRINTER_DONE       = "printer:done"
 
