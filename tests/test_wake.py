from tools.wake import wake


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


def test_wake_returns_elapsed_seconds_once_health_is_200():
    clock = FakeClock()
    answers = iter([None, 503, 200])  # None: connection refused / timeout

    def get(url):
        clock.now += 1
        return next(answers)

    elapsed = wake("https://x.onrender.com/", get=get, clock=clock.time, sleep=clock.sleep, interval=5, limit=90)
    assert elapsed == 13.0  # 1 + 5 + 1 + 5 + 1


def test_wake_gives_up_after_limit():
    clock = FakeClock()

    def get(url):
        clock.now += 10
        return None

    assert wake("https://x.onrender.com", get=get, clock=clock.time, sleep=clock.sleep, interval=5, limit=30) is None
