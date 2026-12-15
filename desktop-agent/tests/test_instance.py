"""One running copy per Windows user: a second launch hands its message over."""

import time

from medrad_agent import instance


def test_second_launch_hands_over(tmp_path):
    path = tmp_path / "instance.json"
    assert instance.send("show", path=path) is False  # nothing running yet
    received = []
    listener = instance.Listener(received.append, path=path)
    try:
        assert instance.send("link medrad-agent://pair?code=ABCD-2345", path=path) is True
        for _ in range(50):
            if received:
                break
            time.sleep(0.02)
        assert received == ["link medrad-agent://pair?code=ABCD-2345"]
    finally:
        listener.close()
    assert not path.exists()
    assert instance.send("show", path=path) is False


def test_wrong_secret_is_ignored(tmp_path):
    path = tmp_path / "instance.json"
    received = []
    listener = instance.Listener(received.append, path=path)
    try:
        path.write_text(path.read_text().replace(listener.secret, "0" * 32))
        assert instance.send("quit", path=path) is False
        time.sleep(0.1)
        assert received == []
    finally:
        listener.close()
