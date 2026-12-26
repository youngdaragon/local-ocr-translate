from local_ocr.loop import loop_reason

NORMAL = ("霧綴町では白芽暦八年六月の朔日旧停車場の待合室を改装した貸本室が戸を開いた室内には地元の製本職人が寄せた本が二百冊並び"
          "壁際には子ども向けの低いベンチも置かれた")


def test_normal_text_is_not_loop():
    assert loop_reason(NORMAL, "stop") is None
    assert loop_reason("짧은 글", "stop") is None
    assert loop_reason("", "stop") is None


def test_token_limit_is_loop():
    assert loop_reason(NORMAL, "length") == "length"


def test_repeat_error_is_loop():
    assert loop_reason("", None, "model runner: repeat limit exceeded") == "repeat_error"


def test_repeated_piece_is_loop():
    assert loop_reason(NORMAL[:30] + "가나다라마바" * 12, "stop") == "pattern"


def test_pattern_ignores_whitespace_and_markup():
    text = "```\n" + "\n".join(["<b>東京 都 庁</b>"] * 10) + "\n```"
    assert loop_reason(text, "stop") == "pattern"


def test_short_repeats_below_threshold_are_not_loop():
    # 4 repeats only (needs >= 5)
    assert loop_reason(NORMAL + "가나다라" * 4, "stop") is None


def test_english_word_loop_detected():
    # 'the cat ' x 6: 36 chars without spaces (< 40), 47 with single spaces -> the English check finds it
    assert loop_reason("the cat " * 6, "stop") == "pattern"


def test_spaced_korean_judged_like_scorer():
    # spaces are removed for ko: 36 chars < 40 -> not a loop
    assert loop_reason("가나다 라마바 " * 6, "stop") is None


def test_full_stop_folded_like_scorer():
    # each form appears 4 times (needs 5); folded 。 -> . it is 8 times
    assert loop_reason(NORMAL[:10] + "甲乙丙。甲乙丙." * 4, "stop") == "pattern"


def test_digit_only_output_uses_english_form():
    assert loop_reason("12 345 " * 6, "stop") == "pattern"
