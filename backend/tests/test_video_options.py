"""
Tests for spotting a model server that refuses per-request frame options
"""
from app.routers_video import media_options_rejected

VLLM_REFUSAL = (
    '{"error":{"message":"litellm.BadRequestError: Hosted_vllmException - Per-request '
    'media_io_kwargs are disabled by default"}}'
)


def test_vllm_refusal_is_recognised() -> None:
    assert media_options_rejected(400, VLLM_REFUSAL)


def test_other_bad_requests_are_not_retried() -> None:
    assert not media_options_rejected(400, '{"error":{"message":"Invalid model name"}}')


def test_other_statuses_are_not_retried() -> None:
    assert not media_options_rejected(500, VLLM_REFUSAL)
    assert not media_options_rejected(200, '{"choices":[]}')
