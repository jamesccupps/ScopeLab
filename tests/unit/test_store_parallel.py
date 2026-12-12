"""Models call tools in parallel: recording the same new device (or service) from several calls at once must not
collide on the database's unique rules."""
import threading

import store


def test_parallel_get_or_create_asset_returns_one_id():
    ids, errors = [], []

    def worker():
        try:
            with store.db() as con:
                ids.append(store.get_or_create_asset(con, "192.0.2.77"))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(set(ids)) == 1 and len(ids) == 20


def test_get_or_create_asset_is_idempotent():
    with store.db() as con:
        a = store.get_or_create_asset(con, "192.0.2.78")
        b = store.get_or_create_asset(con, "192.0.2.78")
    assert a == b
