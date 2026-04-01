"""
簡易同步事件匯流排 —— 用於打斷模組之間的直接依賴。
發佈者不需要知道訂閱者是誰，訂閱者也不需要知道發佈者是誰。
"""

_listeners = {}


def subscribe(event_name, callback):
    """訂閱事件。"""
    _listeners.setdefault(event_name, []).append(callback)


def publish(event_name, **payload):
    """發佈事件，同步呼叫所有訂閱者。"""
    for callback in _listeners.get(event_name, []):
        callback(**payload)


def clear():
    """清除所有訂閱（測試用）。"""
    _listeners.clear()
