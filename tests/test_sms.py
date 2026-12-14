from notifier.messages import build_sms


def test_sms_fits_160_chars():
    text = build_sms({"severity": "HIGH", "host_id": "lab-pc-01", "explanation": "x " * 300})
    assert len(text) <= 160 and text.startswith("[HIGH] lab-pc-01: ") and text.endswith("Check dashboard.")


def test_short_sms_unchanged():
    text = build_sms({"severity": "HIGH", "host_id": "pc", "explanation": "CPU 98% is above the limit of 90%."})
    assert text == "[HIGH] pc: CPU 98% is above the limit of 90%. Check dashboard."
