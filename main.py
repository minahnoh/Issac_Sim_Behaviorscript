# main.py
import omni.kit.app
from .logger import get_logger

logger = get_logger()

def main():
    logger.info("[MAIN] 시뮬레이션 시작")
    app = omni.kit.app.get_app()
    app.play()

if __name__ == "__main__":
    main()
