from app.assistant.fake_model import stream_fake_reply


async def test_fake_model_does_not_ask_for_a_known_color():
    messages = ["کیف آبی خودم را در ماشین جا گذاشتم."]

    reply = "".join([chunk async for chunk in stream_fake_reply(messages, delay=0)])

    assert "چه رنگی است" not in reply
    assert "نشانه" in reply


async def test_fake_model_uses_last_item_mention_in_one_message():
    messages = ["اشتباه گفتم کیف نبود، هدفون بود."]

    reply = "".join([chunk async for chunk in stream_fake_reply(messages, delay=0)])

    assert "هدفون چه رنگی است؟" in reply
    assert "کیف چه رنگی است؟" not in reply
