# logger.py
import logging

# 시뮬레이션 시간 (초 단위)
_sim_time = 0.0
_start_time_set = False
_start_time = 0.0

def set_sim_time(t: float):
    """
    BehaviorScript.on_update()에서 현재 시뮬레이션 시간을 갱신
    """
    global _sim_time, _start_time_set, _start_time
    if not _start_time_set:
        _start_time = t
        _start_time_set = True
    _sim_time = t - _start_time   # 시나리오 시작 기준 경과 시간(초)

class SimFormatter(logging.Formatter):
    def format(self, record):
        # 총 분 단위 계산
        sim_minutes_total = int(_sim_time // 60)

        # 일, 시, 분 계산
        days = sim_minutes_total // (24 * 60)
        hours = (sim_minutes_total % (24 * 60)) // 60
        minutes = sim_minutes_total % 60

        sim_dhm = f"{days:02d}:{hours:02d}:{minutes:02d}"

        # 메시지 포맷팅
        record.msg = f"[{sim_dhm}][{sim_minutes_total}] {record.msg}"
        return super().format(record)

# 전역 로거
logger = logging.getLogger("SimulationLogger")
logger.setLevel(logging.INFO)

console_handler = logging.StreamHandler()
console_handler.setFormatter(SimFormatter("%(message)s"))

file_handler = logging.FileHandler("simulation.log", mode="w", encoding="utf-8")
file_handler.setFormatter(SimFormatter("%(message)s"))

if not logger.handlers:
    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

def get_logger():
    return logger
