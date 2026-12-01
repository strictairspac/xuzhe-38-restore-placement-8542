import logging
import signal
import threading

from src.constants import SWEEP_INTERVAL_MS
from src.database import cache, worker_key
from src.encoding import now_ms
from src.repositories.volumes import sweep_expired
from src.services.execution import execute_next


logger = logging.getLogger(__name__)


def main():
    stopping = threading.Event()

    def stop(_signal, _frame):
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def heartbeat():
        while not stopping.is_set():
            try:
                cache.set(worker_key, "online", ex=12)
            except Exception:
                logger.exception("Heartbeat unavailable")
            stopping.wait(2)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    last_sweep = 0
    try:
        while not stopping.is_set():
            try:
                active = execute_next()
            except Exception:
                logger.exception("Retrying execution loop after service error")
                active = False
            if not active:
                moment = now_ms()
                if moment - last_sweep >= SWEEP_INTERVAL_MS:
                    last_sweep = moment
                    try:
                        # 系统动作没有登录用户：审计 actor 留空
                        sweep_expired(None)
                    except Exception:
                        # 清理失败不致命：下个轮询周期重试，守卫保证不会误删可续取内容
                        logger.exception("Retention sweep failed; will retry")
                stopping.wait(0.35)
    finally:
        thread.join(timeout=3)
        try:
            cache.delete(worker_key)
        except Exception:
            logger.exception("Heartbeat will expire automatically")


if __name__ == "__main__":
    main()
